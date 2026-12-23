# query-api (all instances)

## 1. Purpose

The query API is enforcement point EP3 and the only way to data: it runs approved, named
operations for an open session on exactly the build that session may read, and returns signed
envelopes. It never takes a wall scope, region, agent or build from a request, never runs a query
an agent wrote, and never answers a refusal with an empty result.

One image, `ifp/query-api` (`services/query-api/`), runs as four instances with different
settings and networks. Terms used here:

- **Instance**: one running copy of the image, with its own identity, key and networks.
- **Surface**: the way an operation is called - REST (plain HTTP and JSON) or MCP (Model
  Context Protocol, a standard way to offer tools to an AI agent). Both call the same function.
- **Platform operation**: an operation the platform provides for every contract that lists it,
  rather than a team's template: `semantic_search`, `series_at`, `latest_value`,
  `request_build`, `catalog_lookup`.
- **Identity probe**: a query, run on every request, that asks the build "who are you?" and
  compares the answer with the session token.

## 2. Runs as

| Container | `QUERY_API_MODE` | Identity = audience name = envelope `signer` | Session `kind` it accepts | Allowed callers (`iss`) | Networks | Memory |
|---|---|---|---|---|---|---|
| `query-api-<cell>` | `agents` | `query-api` | `agent` | the agent that is the token's `holder`; `ask-service` for `request_build` and `restriction_check` only | `control`, `serving`, `serving-db`, `embed`, `live-db`, `xr`, the eight agent networks | 256 MiB |
| `steward-query-<cell>` | `steward` | `steward-query` | `steward` | `oversight-service` | `control`, `steward` | 160 MiB |
| `systems-query-<cell>` | `systems` | `systems-query` | `system` | the `sys-<system>` identity that is the token's `holder`, through `api-door` | `control`, `systems`, `serving`, `serving-db` | 160 MiB |
| `xregion-query-<cell>` | `xregion` | `xregion-query` | `xregion` | `xregion-broker` | `xr`, `control`, `serving`, `serving-db` | 160 MiB |

(Network names carry the cell prefix, for example `eu-control`.) Every instance mounts its own
key folder (`assertion.key`, `envelope.key`) and the public keys. The `agents`, `systems` and
`xregion` instances mount the volume `<cell>-build-creds` read-only at `/run/ifp/build-creds`.
The image holds `generated/templates/`, `contracts/`, `openapi/`, `mcp/`, `policy/data.json`
and `release.json`.

What each instance serves:

| Instance | Serves |
|---|---|
| `query-api` | the five agent contracts on both surfaces, with every platform operation a contract lists; `restriction_check` |
| `steward-query` | free-form read-only SPARQL over the record tables (section 8). No contract, no build |
| `systems-query` | the system contracts on both surfaces; its public envelope key. It has no network to `embedding` or `live-db`, so `semantic_search` and `latest_value` are refused there with 404 `not_found` |
| `xregion-query` | only operations whose template has `aggregate: true` (section 9) |

## 3. Settings

| Variable | Type | Default | Used by | Meaning |
|---|---|---|---|---|
| `IFP_CELL`, `IFP_REGION`, `IFP_SERVICE` | string | set by Compose | all | `IFP_SERVICE` is the identity of column 3 above |
| `IFP_KEYS_DIR`, `IFP_LOG_LEVEL` | string | `/run/ifp/keys`, `info` | all | |
| `QUERY_API_MODE` | string | none (required) | all | `agents`, `steward`, `systems` or `xregion` |
| `SESSION_URL` | string | `http://session-service-<cell>:8000` | all | is the session open? |
| `OPA_URL` | string | `http://opa-<cell>:8181` | all | policy engine |
| `REGISTRY_URL` | string | `http://registry-api-<cell>:8000` | all | live build, slot, restrictions, build requests |
| `AUDIT_URL` | string | `http://audit-service-<cell>:8000` | all | audit events |
| `CATALOG_URL` | string | `http://catalog-api-<cell>:8000` | agents, systems | `catalog_lookup` |
| `EMBEDDING_URL` | string | `http://embedding-<cell>:8000` | agents | `semantic_search` |
| `SLOT_URL_TEMPLATE` | string | `http://ontop-slot-{nn}-<cell>:8000` | agents, systems, xregion | `{nn}` = slot number, two digits |
| `SERVING_DB_HOST`, `SERVING_DB_NAME` | string | `serving-db-<cell>`, `serving` | agents, systems, xregion | the build tables |
| `BUILD_CREDS_DIR` | string | `/run/ifp/build-creds` | agents, systems, xregion | per-build credential files |
| `LIVE_DB_HOST`, `LIVE_DB_NAME`, `IFP_PW_LIVE_READER` | string | `live-db-<cell>`, `live`, demo default | agents | `latest_value` |
| `XREGION_URL` | string | `http://xregion-broker:8000` | agents | cross-region requests (section 9.1) |
| `STEWARD_ONTOP_URL`, `STEWARD_ALLWALLS_ONTOP_URL` | string | `http://ontop-steward-<cell>:8000`, `http://ontop-steward-allwalls-<cell>:8000` | steward | the two steward endpoints |
| `QUERY_ENGINE` | string | `ontop` | agents, systems, xregion | how a compiled graph template is run. `ontop`: through the build's slot (step 13). `translated_sql`: the SQL stored in the template's `translated_sql` member is run on `serving-db` as the build's reader; this is the reserved fall-back (`api/ontop-supervisor.md`, 10.2). With `translated_sql` the instance refuses to start (exit 2, log event `template_without_sql`) if a graph template of its contracts lacks the member |
| `QUERY_TIMEOUT_SECONDS` | integer | `20` | all | time limit of one operation |
| `BUILD_DB_POOL_MAX` | integer | `4` | agents, systems, xregion | connections per build |
| `LIVE_FRESH_SECONDS` | integer | `60` | agents | a live value older than this has `freshness_ok = false` |
| `STEWARD_ROW_LIMIT` | integer | `1000` | steward | most rows of one steward query |
| `MCP_ALLOWED_HOSTS` | string | `*` | agents, systems | host names the MCP library answers to |

## 4. The sequence of every request

Every path except health goes through these steps, in this order. A step that fails ends the
request with the status and code shown; nothing later runs.

| # | Step | On failure |
|---|---|---|
| 1 | **Service assertion**: checks 1-8 of `tokens.md`, 1.2. The allow-list is column 5 of section 2 | 401 `assertion_*`, 403 `wrong_cell`, 403 `caller_not_allowed` |
| 2 | **Session token**: checks 1-6 of `tokens.md`, 3.3, with the instance's own audience name. Check 6: an `agent-` or `sys-` caller must equal `holder` | 401 `session_missing`, `session_invalid`, `session_expired`; 403 `wrong_cell`, `session_wrong_audience`, `session_holder_mismatch` |
| 3 | **Session kind** fits the instance (section 2) | 403 `session_kind_not_allowed` |
| 4 | **Session open**: `GET /v1/sessions/{sid}/state` at `session-service`, on every request, never cached | 401 `session_closed`; 503 `session_state_unavailable` |
| 5 | **Contract and operation**: the contract in the path equals the token's `contract`; the operation is in that contract's `operations` or `platform_operations` (file `generated/contracts/<contract>.json`) and this instance serves it | 404 `not_found` (a caller learns nothing about other contracts) |
| 6 | **Audit, opened**: event `query.opened` is written, with the parameters as an encrypted payload. Its id becomes the envelope's `audit_ref` and the `audit_ref` of every later error of this request | 503 `audit_unavailable` |
| 7 | **Parameters**: the body is checked against the operation's schema; each value passes its encoder (`generated-layout.md`, 4.4). The query text is never built from a value that failed | 422 `validation_failed` |
| 8 | **Own rules**: `latest_value` needs the token's `tp.mode = "latest"` | 409 `live_needs_latest` |
| 9 | **Build**: `POST /v1/builds/resolve` at `registry-api` (`api/registry-api.md`, 5.2) with `projection`, `wall_scope` and `time_pair` = the token's `projection`, `wall_scope` and `tp`. The answer names the build, its slot (`slot_no`, `slot_identity`), the standing restriction notice and every restricted entity. Then the build's credential file is read | the registry answers 404 `no_live_build`: 409 `no_build_for_time_pair` for a fixed time pair, 503 `build_unavailable` for `latest`. `slot_no` null or credential file missing: 503 `build_unavailable`. Registry down: 503 `registry_api_unavailable` |
| 10 | **Staleness**: now minus the build's `published_at` (the manifest's `built_at`) is at most the contract's `guarantees.max_build_age_hours` (`latest` only) | 409 `build_too_stale` |
| 11 | **Policy**: `opa` is asked, `ifp/query/allow` (`api/opa-policy.md`, section 6) | 403 `policy_denied`; 503 `policy_unavailable` |
| 12 | **Identity probe** (section 4.1) | 409 `build_identity_mismatch`; 503 `build_unavailable` if the probe cannot run |
| 13 | **Run** the operation: the compiled template is filled (`ifp_common.templates.fill`) and sent to the build's slot (`POST /v1/sparql`, `api/ontop-supervisor.md`, 6.1, with `build_id` and `timeout_seconds`), or the platform operation reads the build's tables. With `QUERY_ENGINE=translated_sql` the template's stored SQL is run on `serving-db` instead of the slot call | 504 `query_timeout`; 503 `build_unavailable` (also for the slot's 502 `ontop_error`, 503 `slot_idle`, `slot_not_ready` and 413 `result_too_large`); the slot's 409 `build_identity_mismatch` is passed on as that code |
| 14 | **Restrictions**: every fact about an entity in `restricted_entities` of step 9 is removed (section 4.2). An operation that skipped step 9 reads `GET /v1/restrictions` at the registry here | 503 `registry_api_unavailable` |
| 15 | **Envelope**: facts are shaped, the envelope is built and signed (`tokens.md`, section 4) | 500 `internal_error` |
| 16 | **Audit, closed**: event `query.closed`, pointing at the opened event, with the build id and the decision id. Only then is the envelope returned | 503 `audit_unavailable` (the envelope is not returned) |

Steps 9, 10 and 12 are skipped by operations that read no build (`request_build`,
`catalog_lookup`); step 9 onward differs in steward mode (section 8).

Every failure from step 7 on is also written as `query.closed` with `outcome = "refused"` (or
`"error"`) and the code, so that each `query.opened` has its pair. Failures of steps 1 to 5 are
written as `call.refused`.

### 4.1 The identity probe

`generated/templates/_platform/identity_probe.json` holds two forms of one question
(`generated-layout.md`, 7.5).

| Form | Sent to | Used for |
|---|---|---|
| SQL: `SELECT build_id, projection, wall_scope, region FROM build_identity` | `serving-db`, on the query API's own connection as the build's reader `r_<hex>` | every operation that reads a build |
| SPARQL `ASK`, with the four platform slots filled | the build's slot | additionally, every operation that goes through the slot |

The expected values are: `build_id` from the registry, `projection`, `wall_scope` and `region`
from the session token. The SQL row must equal all four; the `ASK` must answer true. Otherwise:

- the request is refused with 409 `build_identity_mismatch` - never an empty answer;
- a log line with event `build_identity_alarm`, level `error`, is written (ids only);
- `query.closed` is written with `outcome = "error"`, `reason_code = "build_identity_mismatch"`.

The probe is run on every request; its result is never cached. The same four values fill the
platform slots `{{_build_id}}`, `{{_projection}}`, `{{_wall_scope}}`, `{{_region}}` of every
template, so a template also returns nothing on a build that is not the expected one. The Ontop
supervisor's own admission check is the third, independent barrier.

### 4.2 Restrictions and the withheld block

- A fact is removed when its `subject` (class and id), or the id in any `values` column of type
  `entity`, is an entity of a restriction in force (`restricted_entities` of the registry's
  answer in step 9; the same set as `GET /v1/restrictions` with `state=active`).
- For `semantic_search` a chunk is removed when any entity it references is restricted: any
  entry of the chunk's `refs` (`data-model.md`, 3.3), which always holds the subject. The
  filter runs before the `limit` is applied. A search fact lists the same entities in
  `values.refs`, so a stored search fact is judged by the same rule (5.5). For `series_at` and
  `latest_value` the series' subject counts.
- A fact of a total (an aggregate operation) names no entity, so this rule never removes it.
- A text that names an entity in words without a link to it is not seen by this rule. That is
  a known limit (`demo-world.md`, 7.7).
- Removed facts are not counted anywhere, in the envelope, the logs or the audit event.
- `withheld.items_outside_view` is the build's standing number (`withheld_count` of the build).
- `withheld.standing_restriction_notice` is the registry's `standing_restriction_notice` of
  step 9: true when the cell's `last_restriction_change_at` is later than the build's `live_at`.

## 5. API

All paths need the assertion and the session token (`Authorization: Bearer`), except health.
Shared error codes (`README.md`, 4.4) apply everywhere. This service passes no callee's error on
unchanged: it answers with the codes of this file.

| Method and path | Instances | What |
|---|---|---|
| `POST /v1/<contract>/<operation>` | agents, systems, xregion | one operation, REST surface |
| `POST /mcp/<contract>` | agents, systems | the same operations as MCP tools |
| `GET /openapi/<contract>.json` | agents, systems | the contract's OpenAPI document |
| `GET /.well-known/oauth-protected-resource/mcp/<contract>` | agents, systems | the metadata document MCP asks for |
| `POST /v1/<contract>/<operation>/other-region` | agents | a total from the other cell (section 9.1) |
| `POST /v1/_platform/restriction_check` | agents | check stored envelopes against today's restrictions |
| `POST /v1/steward/sparql` | steward | section 8 |
| `GET /v1/steward/restrictions` | steward | the restriction list, for the compliance screen (section 8.1) |
| `GET /v1/keys/envelope` | systems | the instance's public envelope key |
| `GET /healthz`, `GET /readyz` | all | health |

### 5.1 `POST /v1/<contract>/<operation>` - REST

Request body: the operation's parameters as one JSON object, exactly as the contract's OpenAPI
document describes (`additionalProperties: false`).

```
POST /v1/risk/fund_holding_weight
X-IFP-Assertion: <assertion, iss agent-risk-m001, aud query-api, pth /v1/risk/fund_holding_weight>
Authorization: Bearer <session token>
Content-Type: application/json

{ "fund": "FND-GL-0001", "instrument": "INS-GL-0003" }
```

Response 200: one signed envelope, `{ "body": { ... }, "sig": { ... } }`. The complete example
for this very request is `tokens.md`, section 4.5. Rules for the body:

| Field | How it is filled |
|---|---|
| `kind` | `graph` for a template; `search`, `series`, `live`, `catalog` for platform operations; `aggregate` in xregion mode |
| `operation.surface` | `rest` or `mcp` |
| `operation.template_version` | the compiled template's `version`; `"platform"` for a platform operation |
| `facts` | one per result row, in the order the query returned them; `fact_id` = `<envelope_id>:<n>` from 1 |
| `facts[].statement` | the template's `statement` pattern with the row's values; never text from a caller |
| `facts[].provenance` | `data_product`, `valid_from`, `valid_to`, `known_at` from the row's provenance columns; `owner`, `quality_score`, `freshness_ok`, `synthetic` from the build's `source_stamp` row of that data product |
| `truncated` | true when the query returned more rows than the template's `limit` (it asks for `limit + 1`) |
| `build` | from the registry's build (step 9): `build_id`; `manifest_ref` = `sha256:` + `manifest_sha256`; `projection`, `wall_scope`, `synthetic`, `resident`; `built_at` = `published_at`. Null only where this file says so |

An operation that finds nothing returns 200 with `facts: []`. That is a result, not a refusal.

Errors of this path (beyond section 4):

| Status | Code | When |
|---|---|---|
| 403 | `session_kind_not_allowed` | the token's kind does not fit this instance |
| 404 | `not_found` | unknown contract or operation, another contract's operation, or an operation this instance does not serve |
| 409 | `live_needs_latest` | `latest_value` with a fixed time pair |
| 409 | `no_build_for_time_pair` | no live build for the token's fixed time pair; `request_build` can make one |
| 409 | `build_too_stale` | the live build is older than the contract allows |
| 409 | `build_identity_mismatch` | the identity probe failed |
| 422 | `validation_failed` | a parameter is missing, unknown or refused by its encoder |
| 503 | `build_unavailable` | no live build for `latest`, credential file missing, database refuses the reader, slot not serving |
| 503 | `live_db_unavailable`, `embedding_unavailable`, `catalog_api_unavailable`, `registry_api_unavailable` | that dependency cannot be reached |
| 504 | `query_timeout` | the operation ran longer than `QUERY_TIMEOUT_SECONDS` |

### 5.2 `POST /mcp/<contract>` - MCP

Stateless Streamable HTTP, MCP revision 2026-07-28, served by the official MCP Python SDK
mounted in the same application. There is no MCP session: every POST is one JSON-RPC request,
carries the two platform credentials, and goes through section 4 on its own. The answer is plain
JSON (`Content-Type: application/json`), never a stream.

| MCP method | Answer |
|---|---|
| `server/discover` | the server's name (`ifp-query-api`), version and capabilities (`tools` only) |
| `tools/list` | the `tools` array of `generated/mcp/<contract>.tools.json`, unchanged |
| `tools/call` | runs the operation named `params.name` with `params.arguments` |
| any other method | JSON-RPC error `-32601` (method not found) |

The two headers the revision requires on a POST (`Mcp-Method`, `Mcp-Name`) are set by the
client library; the server refuses a POST whose `Mcp-Method` differs from the body's `method`,
or whose `MCP-Protocol-Version` is not `2026-07-28`, with HTTP 400 `validation_failed` (no
audit pair: no operation was named yet).

Example, the same call as 5.1:

```json
{ "jsonrpc": "2.0", "id": 1, "method": "tools/call",
  "params": { "name": "fund_holding_weight",
              "arguments": { "fund": "FND-GL-0001", "instrument": "INS-GL-0003" } } }
```

```json
{ "jsonrpc": "2.0", "id": 1,
  "result": {
    "content": [ { "type": "text", "text": "{\"body\":{...},\"sig\":{...}}" } ],
    "structuredContent": { "body": { "envelope_id": "env_6a1c3e5f7b9d4f2a8c0e1b3d5f7a9c1e" },
                           "sig": { "alg": "EdDSA", "kid": "eu.query-api.envelope",
                                    "value": "Zm9yLWlsbHVzdHJhdGlvbg" } },
    "isError": false } }
```

(`body` is shown shortened; it is the full body of `tokens.md`, 4.5, with
`operation.surface = "mcp"`. `content[0].text` is the same envelope as one line of JSON.)

How refusals appear:

| Failure | Appears as |
|---|---|
| steps 1 to 4 of section 4 (credentials) | the HTTP status and the platform error body, as on REST. A 401 also has the header `WWW-Authenticate: Bearer resource_metadata="<address of the metadata document>"` |
| any later step, inside `tools/call` | HTTP 200 with `"isError": true`, `"structuredContent": { "status": <HTTP status of the REST surface>, "error": { "code", "message", "audit_ref" } }` and the same object as text in `content` |
| unknown tool name | as above, with status 404 and code `not_found` |

Parity rule: for every contract, the tool names equal the REST operation names, each pair has the
same input schema, and both surfaces return byte-identical envelope bodies for the same request
except for `envelope_id`, `issued_at`, `audit_ref`, the `fact_id` prefixes and
`operation.surface`.

### 5.3 `GET /openapi/<contract>.json`

Returns `generated/openapi/<contract>.openapi.json` unchanged, only to a caller whose session
token names that contract; otherwise 404 `not_found`. Steps 1 to 5 of section 4 apply; no audit
pair is written.

### 5.4 `GET /.well-known/oauth-protected-resource/mcp/<contract>`

The small metadata document the MCP specification requires of a server that asks for a bearer
token (RFC 9728). Needs the assertion only. It reveals nothing but the address itself.

```json
{ "resource": "http://query-api-eu:8000/mcp/risk",
  "authorization_servers": [],
  "bearer_methods_supported": ["header"],
  "resource_name": "IFP query API - contract risk" }
```

`authorization_servers` is empty on purpose: the token is the platform's session token, issued
only by `session-service` to a platform service, never obtained by a client flow. The audience
rule of MCP ("a token must have been issued for this server") is check 5 of `tokens.md`, 3.3.

### 5.5 `POST /v1/_platform/restriction_check`

Caller: `ask-service` only, with a fresh session token of kind `agent` for the same working
context. Used before a stored answer is shown again or used as history: only the query API
instances may read the restriction list, so `ask-service` hands over the stored envelopes and
learns which facts may no longer be shown. Steps 1 to 6, 11, 14 and 16 of section 4 apply
(`request.kind = "restriction_check"`, operation `restriction_check`; no build is read).

Request:

| Field | Type | Required | Meaning |
|---|---|---|---|
| `envelopes` | array of signed envelopes | yes | 1 to 50 envelopes, as stored |

```json
{ "envelopes": [ { "body": { "envelope_id": "env_6a1c3e5f7b9d4f2a8c0e1b3d5f7a9c1e" },
                   "sig": { "alg": "EdDSA", "kid": "eu.query-api.envelope",
                            "value": "Zm9yLWlsbHVzdHJhdGlvbg" } } ] }
```

Checks per envelope: the signature is valid and `signer` is `query-api`; `cell` is this cell
(422 `envelope_invalid` for a bad signature or shape). Then the scope check, by the three reader
rules of `tokens.md`, 4.3:

| Envelope | Scope check | Restricted facts |
|---|---|---|
| `build` is null (kind `catalog`) | skipped: a catalog answer belongs to no build | none; its facts are never in `restricted_fact_ids` |
| `origin` is not null (a total from the other cell, kind `aggregate`) | skipped: `build` describes the other cell's build, so it cannot equal this session's scope | none: totals name no entity |
| every other envelope | `build.wall_scope` equals the session token's `wall_scope` and `build.projection` its `projection`; otherwise 403 `envelope_foreign_session` | the rule of 4.2 |

`ask-service` hands over only envelopes of the conversation the session belongs to; the query
API cannot check that for the first two rows and relies on it.

Response 200 (not an envelope):

| Field | Type | Meaning |
|---|---|---|
| `checked_at` | string | timestamp |
| `restricted_fact_ids` | array of strings | the `fact_id`s that the rule of 4.2 would remove today |
| `standing_restriction_notice` | boolean | as in 4.2, for the cell |
| `audit_ref` | string | id of the `query.opened` event |

```json
{ "checked_at": "2026-12-22T08:00:11Z",
  "restricted_fact_ids": ["env_6a1c3e5f7b9d4f2a8c0e1b3d5f7a9c1e:2"],
  "standing_restriction_notice": true,
  "audit_ref": "evt_3c4d5e6f7a8b49012c3d4e5f6a7b8c9d" }
```

The answer names fact ids the caller already holds; it never names a restricted entity.

### 5.6 `GET /v1/keys/envelope` (systems instance)

Lets a registered system verify envelopes. Needs the assertion of a `sys-*` identity; no session.

```json
{ "kid": "eu.systems-query.envelope", "alg": "EdDSA",
  "public_key_pem": "-----BEGIN PUBLIC KEY-----\nMCowBQYDK2VwAyEA...\n-----END PUBLIC KEY-----\n" }
```

### 5.7 Health

`GET /healthz` and `GET /readyz` as in `README.md`, 4.3. Readiness checks by mode:

| Check | Modes | Means |
|---|---|---|
| `keys` | all | own keys and `public/keys.json` loaded |
| `generated` | all | contracts, templates, tool lists and `release.json` loaded and consistent (every operation of every contract has a compiled template with `identity_check: true`) |
| `session_service`, `policy`, `audit`, `registry` | all | `/healthz` of each (`/health` for `opa`) |
| `build_creds` | agents, systems, xregion | `BUILD_CREDS_DIR` is readable |
| `live_db` | agents | a `SELECT 1` as `live_reader` |
| `steward_ontop` | steward | `/healthz` of `ontop-steward` |

A missing build does not make the service "not ready": it is a per-request refusal.

## 6. Platform operations

Called exactly like template operations (`POST /v1/<contract>/<name>`, or the MCP tool `<name>`)
and only when the contract lists the name under `platform_operations`. The compiler writes these
input schemas into the OpenAPI document and the tool list of each contract that lists them.

### 6.1 `semantic_search` - search the build's text chunks by meaning

| Parameter | Type | Required | Limits |
|---|---|---|---|
| `text` | string | yes | 1 to 500 characters |
| `limit` | integer | no (default 5) | 1 to 20 |
| `profile` | string or null | no | a chunk profile of the projection spec |
| `subject_class` | string or null | no | an ontology class of the contract, for example `ifp:Issuer` |

The text is embedded by `embedding-<cell>` (`api/embedding.md`); the build's `chunk` table is
searched by cosine distance on the query API's own connection as the build's reader. Envelope
`kind = "search"`. One fact per chunk, nearest first:

| Fact field | Value |
|---|---|
| `statement` | the chunk's `text` (composed by the builder from the projection spec, never by a model) |
| `subject` | `class` = the chunk's `subject_class` as an ontology term (the chunk table holds it in snake case, `issuer`: it is written `ifp:Issuer`), `id` = `subject_id`, `label` = `subject_id` |
| `values` | `chunk_id`, `profile`, `similarity` (string, 0 to 1, three decimals: 1 minus the cosine distance), `refs` (string: the chunk's referenced entities, each as `<class in snake_case>/<id>`, sorted, separated by one space; for example, from a Risk build, `"holding/HLD-PRT-EU-M001-INS-GL-0042 instrument/INS-GL-0042 issuer/ISS-GL-0042 mandate/MND-EU-001 portfolio/PRT-EU-M001"`: the mandate is there because its name stands in the text of the chunk) |
| `provenance` | `data_product` = the chunk's `source`; `valid_from`, `known_at` from the chunk; `valid_to` null; the rest from `source_stamp` |

```json
{ "text": "pending deals in utilities", "limit": 3, "profile": null, "subject_class": null }
```

`truncated` is false: the nearest `limit` chunks are the whole answer asked for. The distance is
computed for every chunk of the build (exact search; a build holds a few hundred chunks), so a
filter or the restriction rule never makes the answer shorter than `limit` while more chunks
remain.

### 6.2 `series_at` - points of a series, as the build holds them

| Parameter | Type | Required | Limits |
|---|---|---|---|
| `series` | string | yes | a series id, 1 to 64 characters of `A-Z a-z 0-9 . _ -` |
| `from`, `to` | date or null | no | inclusive bounds on the point's date |
| `limit` | integer | no (default 30) | 1 to 500 |

Reads the build's `tick_slice` table (the series the projection spec names, at the build's time
pair). Envelope `kind = "series"`; `truncated` is true when the series holds more points within
the dates than `limit`. One fact per point, newest first:

| Fact field | Value |
|---|---|
| `statement` | `"<series> was <value> <unit> at <ts>."` |
| `subject` | the row's `subject_class`, `subject_id`; `label` = the series id |
| `values` | `series`, `ts` (timestamp), `value` (string), `unit`, `kind` |
| `provenance` | `data_product` = the row's `source`; `valid_from` = the date of `ts`; `valid_to` null; `known_at` from the row; the rest from `source_stamp` |

A value of a `numeric(20,8)` column (series values here, live values in 6.3) is written without
trailing zeros, but with at least two decimal places: `48.20`, `0.125`. This rule is for these
two operations only. A decimal of a graph template is written with the fixed scale of its
column (`generated-layout.md`, 2.4; the compiled template names the scale), whatever form the
slot returned: `weight_pct` has scale 1 and is `"4.5"`, never `"4.50"`; a factor exposure has
scale 2 and is `"0.42"` or `"0.00"`. Statements use the same form. The routine is
`ifp_common.decimals.fixed` (`tokens.md`, 8.12); a computed value is rounded half up. A
`dateTime` value is written in UTC with `Z`, whatever form the slot returned (Ontop returns
`2026-12-18T06:00:00+00:00`).

```json
{ "series": "EOD-INS-GL-0001", "from": null, "to": null, "limit": 1 }
```

### 6.3 `latest_value` - the latest tick value, labelled live

| Parameter | Type | Required | Limits |
|---|---|---|---|
| `series` | string | yes | as in 6.2 |

Refused with 409 `live_needs_latest` unless the token's `tp.mode` is `latest`. The session's
live build is still found and probed (steps 9 to 12); its facts fill `build`, `versions` and
`withheld`. The value is read from `live.latest_value` in `live-db`, inside a transaction that
starts with `SET LOCAL ifp.walls = '<the token's walls as a text[] literal>'`, so row-level
security hides every series behind a wall outside the session's scope. A series that is hidden
or does not exist gives `facts: []`.

**Stated limit: one barrier of its own.** For builds the query API is backed by a second,
independent barrier (a database role per build). For `live.latest_value` there is one database
role, `live_reader`, for every wall scope, and the row filter depends on the value the query API
itself sets. A fault in the query API's code could therefore show a live value of another wall.
This is accepted for the demo because the only walled live series is one synthetic mandate mark
per cell, the write side has its own barrier (the tick's walls are checked at ingestion), and
the wall tests cover it (test 20). A production build gives each wall scope its own database
role for the live store. Envelope `kind = "live"`; the one fact:

| Fact field | Value |
|---|---|
| `statement` | `"<series> is <value> <unit> as of <ts> (live)."` |
| `subject` | the row's `subject_class`, `subject_id`; `label` = the series id |
| `values` | `series`, `ts`, `value`, `unit`, `kind`, `seq` |
| `provenance` | `data_product` = the row's `source`; `valid_from` = the date of `ts`; `valid_to` null; `known_at` from the row; `freshness_ok` = the row's `known_at` is at most `LIVE_FRESH_SECONDS` old; `owner`, `quality_score`, `synthetic` from the build's `source_stamp` row of that product, or null if the build has none |
| `live` | `true` |

```json
{ "series": "TICK-INS-GL-0001" }
```

### 6.4 `request_build` - ask for a build for an earlier date

Callers: the agent that holds the session, or `ask-service`. The session's own `tp` does not
matter; the build is asked for the token's `projection` and `wall_scope` and the pair given here.

| Parameter | Type | Required | Limits |
|---|---|---|---|
| `as_of` | date | yes | not after the date of `known_at` |
| `known_at` | timestamp | yes | not in the future |

```json
{ "as_of": "2026-06-30", "known_at": "2026-07-15T23:59:59Z" }
```

The query API asks `opa` (step 11), then calls `POST /v1/build-requests` at `registry-api`
(`api/registry-api.md`, 5.6) with `kind = "requested"`, `time_mode = "fixed"`, the two times,
the token's `projection` and `wall_scope`, and `requested_by` = `person:<the token's sub>`. The
registry keeps the queue and applies the caps; it returns the existing request when the same
pair was already asked for, so calling again is how a caller checks progress. Response 202 while
the build is not live, 200 once it is (not an envelope):

| Field | Type | Meaning |
|---|---|---|
| `request_id` | string | `req_` + 32 hex |
| `status` | string | the registry's request status: `queued`, `claimed`, `done`, `failed`, `refused` |
| `projection`, `wall_scope` | string | from the token |
| `time_pair` | object | `{ "mode": "fixed", "as_of", "known_at" }` |
| `build_id` | string or null | once claimed |
| `refusal_code` | string or null | the registry's `refusal_code`, else its `failure_code`: for example `row_cap_exceeded`, `time_pair_not_allowed`, `publish_test_failed` |
| `audit_ref` | string | id of the `query.opened` event |

```json
{ "request_id": "req_8f7e6d5c4b3a29180f7e6d5c4b3a2918", "status": "queued",
  "projection": "risk", "wall_scope": "eu-m001",
  "time_pair": { "mode": "fixed", "as_of": "2026-06-30", "known_at": "2026-07-15T23:59:59Z" },
  "build_id": null, "refusal_code": null,
  "audit_ref": "evt_4d5e6f7a8b9c40123d4e5f6a7b8c9d0e" }
```

Errors: 429 `queue_cap_reached` (the person's daily cap of requested builds) and 503
`no_free_slot`, both passed on from the registry; 422 `validation_failed`; 403 `policy_denied`.
Audit: besides the pair of section 4, the event `build.requested` when the registry made a new
request (`fields`: `request_id`, `projection`, `time_mode`); the registry writes that event only
for requests by a service.

### 6.5 `catalog_lookup` - facts about data products

| Parameter | Type | Required | Limits |
|---|---|---|---|
| `kind` | string | yes | `data_product`, `quality`, `freshness`, `lineage`, `glossary_term`, `quality_below_target`, `stale` |
| `product` | string or null | for the first four kinds | a data product id, for example `alternative.esg_scores` |
| `term` | string or null | for `glossary_term` | an ontology term, for example `ifp:Issuer` |

```json
{ "kind": "quality_below_target", "product": null, "term": null }
```

The query API calls `catalog-api-<cell>` with the caller's session token; the catalog filters
its entries by the token's walls. Which route answers which kind: `api/catalog-api.md`, 5.11.
Envelope `kind = "catalog"`, `build = null`,
`time_pair = { "mode": "latest", "as_of": <today>, "known_at": <now> }`,
`withheld = { "items_outside_view": 0, "standing_restriction_notice": false }`. One fact per
entry; `subject.class` is `ifp:DataProduct` (or the term's kind), `provenance.data_product` is
the product id, the other provenance fields are null except `synthetic` (and `freshness_ok`,
which is false: a catalog fact describes no data of a build). The statement is composed by the
query API from the catalog's values, one fixed sentence per kind (for example
`"alternative.esg_scores has a quality score of 0.950 against a target of 0.980."`). The
product named in `product` (first four kinds) and the term (`glossary_term`) are required
there and refused elsewhere (422 `validation_failed`).

| `kind` | `values` of each fact |
|---|---|
| `data_product` | `product`, `family`, `owner`, `residency`, `synthetic`, `contract_version` |
| `quality` | `product`, `score`, `target`, `measured_at` |
| `quality_below_target` | `product`, `score`, `target`, `measured_at` - one fact per product whose latest score is below its target |
| `stale` | `product`, `target_seconds`, `last_loaded_at`, `freshness_ok` - one fact per product whose `freshness_ok` is false (as `freshness`) |
| `freshness` | `product`, `target_seconds`, `last_loaded_at`, `freshness_ok` |
| `lineage` | `product`, `input` - one fact per input product (the catalog's `upstream`, depth 1) |
| `glossary_term` | `term`, `kind`, `label`, `definition`, `domain`, `fibo_iri` |

The catalog's 404 `not_found` (unknown, or outside the session's walls) gives `facts: []`.

## 7. Credentials: what is checked, in one place

| Credential | Checks | Where |
|---|---|---|
| Service assertion | signature, lifetime, audience = own identity, cell, method and path, one use, caller on the allow-list | step 1 |
| Session token | signature and type, lifetime, cell, audience contains own identity, holder = the calling agent or system, kind fits the instance, still open at `session-service` | steps 2 to 4 |
| Keycloak token | never accepted. A request that carries one fails step 2 with 401 `session_invalid` | - |
| Approval token | never accepted | - |

Read from the token and from nowhere else: `wall_scope`, `walls`, `region`, `agent`,
`projection`, `contract`, `tp`, `sub`, `run`. A request body or query string that names any of
them is refused by the schema (422 `validation_failed`).

## 8. Steward mode: `POST /v1/steward/sparql`

Free-form, read-only SPARQL over the record tables in place, for data stewards and compliance
officers. Caller: `oversight-service` with a session token of kind `steward`.

| Field | Type | Required | Meaning |
|---|---|---|---|
| `query` | string | yes | 1 to 8000 characters; `SELECT` or `ASK` only |
| `all_walls` | boolean | yes | true = send to the all-walls endpoint |
| `limit` | integer | no (default 200) | 1 to `STEWARD_ROW_LIMIT` |

```json
{ "query": "PREFIX ifp: <https://ifp.example/ontology#> SELECT ?f ?n WHERE { ?f a ifp:Fund ; ifp:name ?n } LIMIT 10",
  "all_walls": false, "limit": 200 }
```

Steps 1 to 6 of section 4 apply, then:

| Step | On failure |
|---|---|
| the query parses as SPARQL and is a `SELECT` or `ASK`; no update form, no `SERVICE`, no path of unknown length | 422 `query_not_allowed` |
| `all_walls` true: the token has `all_walls = true`, a basis in `flags.all_walls_basis`, and `flags.all_walls_exp` in the future | 403 `all_walls_not_approved` |
| `opa`, `ifp/query/allow` with `request.kind = "steward_sparql"` | 403 `policy_denied` |
| the query is sent to `ontop-steward` (rows behind no wall) or `ontop-steward-allwalls` (every row): `POST /v1/sparql` (`api/ontop-supervisor.md`, 6.1) with `query` and `timeout_seconds`, no `build_id`, the assertion and the session token. The supervisor repeats the checks of `tokens.md`, 3.3, lines 9 and 10 | the supervisor's error is passed on unchanged, except 422 `sparql_rejected`, which becomes 422 `query_not_allowed`; not reachable: 503 `ontop_steward_unavailable` |
| restrictions (`GET /v1/restrictions` at the registry): in a session that is not all-walls, every row with a value that is the address of a restricted entity (`https://ifp.example/id/<class>/<id>`) is removed. An all-walls session sees every row of the cell | 503 `registry_api_unavailable` |

Response 200: a signed envelope, `signer = "steward-query"`, `kind = "graph"`, with these
differences from section 5.1: `operation = { "contract": "steward", "name": "sparql",
"template_version": "free-form", "surface": "rest" }`; `build = null`; `time_pair` as in 6.5;
`withheld.items_outside_view = 0`; one fact per result row with `statement =
"Row <n> of a steward query."`, `subject = { "class": null, "id": null, "label": null }`,
`values` = variable name to value (every value a string or null), and every provenance field
null. `truncated` is true when `limit` cut the result. An `ASK` gives one fact with
`values = { "result": "true" }` or `"false"`.

The query text is the encrypted payload of `query.opened` (kind `parameters`); `operation` is
`steward/sparql`, `fields.kind` is `steward_sparql`.

### 8.1 `GET /v1/steward/restrictions`

The restriction list, for the compliance screen. Caller: `oversight-service` with a steward
session token whose `flags.oversight` is true (the person is a compliance officer). Without the
flag: 403 `oversight_session_required`, checked here after step 3 and again by the policy
(step 11). `oversight-service` has its own role gate in front; this is the second barrier. Query parameter: `state` = `active` (default) or `all` (with removed entries).
Steps 1 to 6, 11 and 16 of section 4 apply (`request.kind = "restriction_list"`, operation
`restriction_list`). The answer is the registry's (`GET /v1/restrictions`,
`api/registry-api.md`, 5.4), unchanged and unsigned, plus `audit_ref` (the `query.opened`
event):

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

This path shows restricted entities. `oversight-service` calls it only for a person whose role
has `oversight: true` (`api/oversight-service.md`); the session token has no claim for that
role, so this instance cannot check it again.

## 9. Cross-region mode

Caller: `xregion-broker`, with a session token of kind `xregion` (`flags.aggregate_only` true).
Path: `POST /v1/<contract>/<operation>`. Section 4 applies in full, with these extra rules:

| Rule | On failure |
|---|---|
| the compiled template has `aggregate: true` | 403 `aggregate_only` |
| every parameter of the template is of type `enum` or `boolean` | 403 `aggregate_only` |
| the session has asked for fewer than `caps.xregion_queries_per_session` (3) totals (counted in memory per `sid`) | 429 `xregion_budget_exhausted` |
| every result row carries the integer column `group_size`; a row with `group_size` below `caps.xregion_min_group_size` (5) is dropped and not counted | - |
| a template marked aggregate that returns a row without `group_size` | 500 `internal_error`; nothing is returned |
| a row of a total holds a value of an `enum` column that is not in the column's `values`, or any value that is an address (an IRI). This check also runs in an ordinary session | 500 `internal_error`; nothing is returned |

Both numbers are read from `generated/policy/data.json` (`caps`); there is no setting for them.

Envelope `kind = "aggregate"`, `signer = "xregion-query"`, `run_id = null`, `origin = null`;
every fact has `values.group_size`. A total whose every group is too small is an envelope with `facts: []`.
A fact of a total names no entity and no record, here and in an ordinary session alike:
`subject.class` and `subject.id` are null, no value is an entity, and the provenance has no
data product, owner, dates or quality score (`generated-layout.md`, 4.4). A total carries no
free text either: its columns are numbers, booleans and texts of closed lists that the
template states (`values`), and the label is made of such texts only. So nothing that crosses
to the other cell names a walled entity or one record, by an id or in words.
Platform operations are not served. In an ordinary session (agents instance, inside one cell)
the same operation is served like any other and returns every group: the person is entitled to
the single records there.

### 9.1 The home side: `POST /v1/<contract>/<operation>/other-region`

Served by the agents instance, for every operation of the contract whose template has
`aggregate: true`; as an MCP tool it is named `<operation>__other_region`. The body is the
operation's parameters. The other half of this exchange is `api/xregion-broker.md`, section 7.

1. Steps 1 to 8 and 11 of section 4 (`request.kind = "other_region"`; no build of this cell
   is read; `query.opened` has `operation` = `<contract>/<operation>/other-region`).
2. `POST /v1/aggregate` at `xregion-broker` with the assertion and the caller's session token:
   `{ "contract", "operation", "parameters" }`. The broker's errors are passed on unchanged.
3. The remote envelope is checked: signature valid with the remote cell's key
   (`GET /v1/keys/{cell}/envelope` at the broker, fetched once and pinned), `kind` is
   `aggregate`, `signer` is `xregion-query`, every fact has an integer `values.group_size` of at
   least `caps.xregion_min_group_size`, every fact has `subject.class` and `subject.id` null,
   and every value of an `enum` column is in the `values` of the home side's own compiled
   template (both cells run the same release). Otherwise 502 `xregion_remote_invalid`: the
   remote cell must already have dropped every smaller group and every row outside the closed
   lists, so such a fact here is a fault of the other side, and nothing of that envelope is
   used.
4. A home envelope is built and signed as the broker's contract lays down: `kind = "aggregate"`,
   `signer = "query-api"`, the home `session_id`, `run_id` and `audit_ref`,
   `operation.name` = `<operation>/other-region`, `build` = the remote envelope's with
   `resident = true`, facts renumbered, and `origin` naming the remote cell, envelope and audit
   reference.
5. Step 16.

## 10. Audit events it writes

Sent with `AuditClient` to `POST /v1/events` at `audit-service` (`api/audit-service.md`, 5.1
and section 6), with the assertion and the caller's session token; closed events need the
assertion only. The session ids (`session_id`, `run_id`, `turn_id`, `conversation_id`,
`wall_scope`, `actor`) are taken by the audit service from the session token.

| Event | When | Outcome | What it carries |
|---|---|---|---|
| `release.loaded` | at every start (assertion only) | `ok` | `fields`: `release`, `ontology_version`, `compiler_version`, `parts`, `contract_versions` |
| `call.refused` | steps 1 to 5 fail (assertion only) | `refused` | `reason_code`; `fields`: `caller`, `path`, `method` |
| `query.opened` | step 6, before any data is read | `ok` | `ids`: `operation` = `<contract>/<operation>`; `fields`: `surface`, `caller`, `instance`; payload kind `parameters` (json: the request body) |
| `query.closed` | step 16, or at any refusal after step 6 | `ok`, `refused` or `error` | `pair_of` = the opened event; `ids`: `build_id`, `decision_id` (each when known); `reason_code`; `fields`: `envelope_id` (null when none was made), `kind`, `fact_count`, `truncated`, `template_version`, `duration_ms`, `standing_restriction_notice`; payload kind `envelope` (json: the signed envelope, when there is one), with `subjects` = `data_subject:<Class>/<id>` for every entity in the facts whose class the ontology marks as describing a person |
| `build.requested` | `request_build`, when the registry made a new request | `ok` | `fields`: `request_id`, `projection`, `time_mode` |

For the home side of a cross-region total (9.1) `query.closed` also carries `fields`:
`origin_cell`, `origin_envelope_id`, `origin_audit_ref`.

No field ever holds a parameter value, a fact value or query text; those travel only as
encrypted payloads.

## 11. Calls it makes

| Callee | What | Credential | When |
|---|---|---|---|
| `session-service` | `GET /v1/sessions/{sid}/state` | assertion | step 4, every request |
| `opa` | `POST /v1/data/ifp/query` | assertion | step 11 |
| `registry-api` | `POST /v1/builds/resolve` (build, slot, restricted entities, standing notice); `GET /v1/restrictions`; `POST /v1/build-requests` (`api/registry-api.md`, 5.2, 5.4, 5.6) | assertion | step 9; step 14 without a build, `restriction_check`, steward mode; `request_build` |
| `audit-service` | `POST /v1/events`: events of section 10 (`api/audit-service.md`) | assertion + session; closed events assertion only | steps 6 and 16 |
| `ontop-slot-<nn>` | `POST /v1/sparql`: the filled-in SPARQL, and the `ASK` probe (`api/ontop-supervisor.md`); the assertion's `aud` is the build's `slot_identity` | assertion + session | steps 12 and 13 |
| `serving-db` | SQL probe; `chunk`, `tick_slice`, `source_stamp`, `withheld_count`, `build_identity` of one build, as `r_<hex>` | the build's own reader | steps 12 and 13 |
| `embedding` | embed the search text (`api/embedding.md`) | none | `semantic_search` |
| `live-db` | `live.latest_value` as `live_reader` under row-level security | database password | `latest_value` |
| `catalog-api` | `GET /v1/products`, `/v1/products/{id}`, `/v1/products/{id}/lineage`, `/v1/glossary`, `/v1/glossary/{term}` (`api/catalog-api.md`, 5.11) | assertion + session | `catalog_lookup` |
| `ontop-steward`, `ontop-steward-allwalls` | `POST /v1/sparql` | assertion + session | steward mode |
| `xregion-broker` | `POST /v1/aggregate`; `GET /v1/keys/{cell}/envelope` (`api/xregion-broker.md`) | assertion + session; assertion | section 9.1 |

## 12. Data it owns

None. It owns no table and writes no file. It reads `BUILD_CREDS_DIR/<build_id>.json`
(`tokens.md`, section 6) and holds its envelope key.

## 13. Failure behaviour

| What is down | What the query API does |
|---|---|
| `session-service` | refuses every request: 503 `session_state_unavailable` |
| `audit-service` | refuses every request: 503 `audit_unavailable`. Nothing is read |
| `opa` | refuses every request: 503 `policy_unavailable` |
| `registry-api` | refuses every request that needs a build or the restriction list: 503 `registry_api_unavailable` |
| the build's slot, `serving-db`, or the credential file | 503 `build_unavailable` for that build only; other builds are served |
| `embedding`, `live-db`, `catalog-api` | only the operation that needs it: 503 `embedding_unavailable`, `live_db_unavailable`, `catalog_api_unavailable` |
| the audit service fails between step 6 and step 16 | 503 `audit_unavailable`; the envelope is dropped. The opened event without its pair is a finding of the audit verify command |
| own restart | nothing is lost; no state is kept between requests |

It never falls back to another build, another slot, an older build, or an unfiltered answer.

## 14. Test plan

Unit tests run in the image's `test` target against fakes of every callee and a PostgreSQL test
container that holds two small build schemas. Barrier cases are repeated in the running stack by
`wall-tests` and by the hostile agent.

| # | Case | Expected |
|---|---|---|
| 1 | happy path, REST: `risk-q2` as `agent-risk-m001` in `eu-m001` | 200; envelope verifies; 1 fact, `weight_pct` `"4.5"`; `query.opened` then `query.closed` |
| 2 | happy path, MCP: the same through `tools/call`; `tools/list` | body identical to case 1 except the fields the parity rule names; the tool list equals the generated file |
| 3 | parity: for every contract, REST operation names = tool names and the schemas are equal | pass |
| 4 | every test question of `demo-world.md`, section 8, in its scope | the expected facts, and no other fact values |
| 5 | assertion: missing, replayed, wrong audience, other cell, `wall-tests` identity | the codes of `tokens.md`, 1.2; `call.refused` |
| 6 | session token: missing; bad signature; expired; other cell; audience without `query-api` (a steward token) | 401, 401, 401, 403 `wrong_cell`, 403 `session_wrong_audience` |
| 7 | holder: `agent-client-m001` presents a token whose holder is `agent-risk-m001` | 403 `session_holder_mismatch` |
| 8 | closed session: the same token after `ask-service` closed it; `session-service` stopped | 401 `session_closed`; 503 `session_state_unavailable` |
| 9 | another contract: a risk token calls `/v1/client/mandate_client`, and the tool list of `/mcp/client` | 404 `not_found` both |
| 10 | a request body that names `wall_scope`, `region`, `build_id` or an unknown field | 422 `validation_failed`; no query is built |
| 11 | encoder attacks: an entity id with a quote, a space, `>`; a string with a line break; SPARQL fragments in every parameter type | 422 `validation_failed`; the slot receives nothing |
| 12 | wall: in scope `eu-m001`, ask for the portfolio of `M-EU-002`; search for the `M-EU-002` marker text | `facts: []`; no `WALLMARK-MEU002-` string anywhere in the envelope |
| 13 | identity probe: registry points the pair at a build of another wall scope; the build schema's `build_identity` row is altered | 409 `build_identity_mismatch`; alarm log line; `query.closed` with `outcome = "error"`; no facts |
| 14 | no build: fixed time pair without a build; `latest` with no live build; credential file removed; slot stopped | 409 `no_build_for_time_pair`; 503 `build_unavailable` (three times) |
| 15 | stale build: `built_at` older than `max_build_age_hours` | 409 `build_too_stale` |
| 16 | policy: `opa` says no; `opa` stopped | 403 `policy_denied`; 503 `policy_unavailable` |
| 17 | audit: service stopped before the request; stopped after `query.opened`; a refused request (unknown parameter) | 503 `audit_unavailable` both, no envelope leaves; one `query.opened` and one `query.closed` with `outcome = "refused"` |
| 18 | restriction (case P5): before; after the restriction; after its removal | 2 facts; 0 facts and `standing_restriction_notice` true, no count of removed facts; 2 facts and the notice still true |
| 19 | restriction and search: "Halcyon Robotics" after the restriction, in a risk build and in a client build | no chunk whose `refs` hold `ISS-GL-0042` or `INS-GL-0042`: not the issuer's or instrument's own chunk, not the chunk of the holding in that instrument, not the chunk of the engagement `ENG-EU-0001`; a stored search fact with such `refs` is listed by `restriction_check` |
| 20 | `latest_value`: `TICK-INS-GL-0001`; `MARK-PRT-EU-M001` in `eu-m001` and in `eu-public`; with a fixed time pair | 1 live fact; 1 fact and `facts: []`; 409 `live_needs_latest` |
| 21 | `series_at`: `EOD-INS-GL-0001`, limit 1 | value `"48.20"`, unit `EUR`, date `2026-12-18` |
| 22 | `catalog_lookup`: `quality_below_target`; `data_product` with a walled product in scope `eu-public` | 1 fact: `alternative.esg_scores`, `0.950`, `0.980`, `build` null; `facts: []` |
| 23 | `request_build`: first call; same pair again; over the daily cap; no free slot; future `known_at`; by `ask-service`; once the build is live | 202 `queued` and `build.requested`; same `request_id`, no second event; 429 `queue_cap_reached`; 503 `no_free_slot`; 422; 202; 200 with `status` `done` |
| 24 | point in time (case P1): `risk-q2` on builds of the three time pairs | `4.0`, `4.2`, `4.5` as `demo-world.md`, 7.2 |
| 25 | truncation: a template with `limit` 2 over 3 rows | 2 facts, `truncated` true |
| 26 | `restriction_check`: by `ask-service` with stored envelopes; by an agent; an envelope with a broken signature; an envelope of another wall scope | the restricted fact ids; 403 `caller_not_allowed`; 422 `envelope_invalid`; 403 `envelope_foreign_session` |
| 27 | systems instance: sample system calls its two operations; a third operation of `ops`; an agent token; a walled scope cannot be obtained | 200 twice; 404; 403 `session_kind_not_allowed`; (refused by `session-service`) |
| 28 | steward instance: steward query not all-walls; `all_walls` without the claim; an `INSERT`; a `SERVICE` clause; an agent as caller | 200 with rows behind no wall only; 403 `all_walls_not_approved`; 422 `query_not_allowed` twice; 403 `caller_not_allowed` |
| 29 | xregion instance: an aggregate template with groups of 3 and 7 members; a non-aggregate template; a fourth total in one session | only the group of 7; 403 `aggregate_only`; 429 `xregion_budget_exhausted` |
| 31 | steward restrictions: list after case P5 with `carl.compliance`'s session; by `query-api` (agents instance); **barrier**: with the session of `stella.steward` (a data steward, `flags.oversight` false) | the restriction with both entities; 404 `not_found`; 403 `oversight_session_required`, no entity returned |
| 32 | other-region: the home envelope; a remote envelope with a group below the minimum; a broker error | `signer` `query-api`, `build.resident` true, `origin` filled; 502 `xregion_remote_invalid`; passed on unchanged |
| 33 | `restriction_check` with an envelope of kind `catalog` (`build` null) and with a home envelope of a cross-region total (`origin` not null) | 200; neither is refused; none of their facts is listed |
| 34 | **the reserved fall-back**: `risk/fund_holding_weight` for `risk-q2` with `QUERY_ENGINE=ontop` and with `QUERY_ENGINE=translated_sql` | the same facts, values and provenance; with `translated_sql` and a wrong build id bound, no row and 409 `build_identity_mismatch` |
| 35 | `QUERY_ENGINE=translated_sql` with a graph template that has no `translated_sql` member | the instance does not start (exit 2) |
| 36 | decimals: `risk-q2` and `trading-q2`; `risk-slice`; a slot that returns `4.50` for a column of scale 1 | `weight_pct` is `"4.5"`; the close is `"48.20"`; changes `"-0.12"` and `"0.00"`; `"4.5"` |
| 37 | a total, `holding_totals`, in an ordinary session and in a cross-region session | every fact has `subject.class` and `subject.id` null, the label `Weight band large` or `Weight band other`, no entity value, and a provenance without data product and dates |
| 38 | the slice: `factor_exposure_changes` for `PRT-EU-M001` in `eu-m001` | 8 facts in the order of `demo-world.md`, 7.3: MOMENTUM `-0.12` first, TERM `0.00` last |
| 39 | **barrier**: a test template marked aggregate whose query returns a group label outside its `values` (a client name); one that returns an address | 500 `internal_error` both, in an ordinary and in a cross-region session; no envelope. On the home side a remote envelope with such a label, or with a `subject.id`, is refused: 502 `xregion_remote_invalid` |
| 40 | a `dateTime` column for which the slot returns `2026-12-18T06:00:00+00:00`; a computed decimal for which it returns `37.40000000000000000000`, scale 2 | `"2026-12-18T06:00:00Z"`; `"37.40"` |
| 30 | logs and audit fields hold no parameter value, fact value or query text | pass |

## Choices made here

- Every credentialed request writes one `query.opened` / `query.closed` pair; `query.opened` is
  written before parameter checks, policy and data access, and its id is the envelope's
  `audit_ref`. Credential failures are `call.refused`.
- The policy decision is asked after the build is found, so the build's identity is part of what
  `opa` checks; the build id and the decision id are recorded on `query.closed`.
- The identity probe runs in both forms: SQL for every operation that reads a build, plus the
  SPARQL `ASK` when the operation goes through the slot.
- The restricted entities and the session state are read on every request, never cached. For
  an operation on a build they arrive with the registry's answer that names the build.
- An entity value matches a restriction by id (business ids are unique across classes).
- Codes added here: `session_kind_not_allowed`, `no_build_for_time_pair`, `build_too_stale`,
  `query_timeout`, `query_not_allowed`, `aggregate_only`. Used from other files:
  `xregion_budget_exhausted`, `xregion_remote_invalid`.
- No live build for `latest` is 503 `build_unavailable`; no build for a fixed pair is 409
  `no_build_for_time_pair`, because the caller can cure that one with `request_build`.
- A hidden or absent live series gives `facts: []` (as `demo-world.md` expects); it does not
  reveal which of the two it is.
- `request_build` returns a plain status document, not an envelope, and is idempotent per time
  pair; calling it again is how progress is checked.
- The restriction list for the compliance screen is served by the steward instance, because only
  query API instances may read it at the registry.
- The home side of a cross-region total is its own path (`.../other-region`); the remote total is
  checked and signed again as a home envelope.
- `restriction_check` is a platform path for `ask-service`, not an agent tool: it lets stored
  answers be reopened under today's restrictions without giving anyone else the restriction list.
- Steward envelopes have no build and no provenance; rows of a session that is not all-walls
  still pass the restriction filter.
- Aggregate templates expose their group size in a column named `group_size`.
- MCP refusals after the credential checks are tool results with `isError: true` that carry the
  platform error object and the HTTP status the REST surface would have used.
- The metadata document for MCP lists no authorization server; the host-name check of the MCP
  library is switched off (`MCP_ALLOWED_HOSTS=*`) because no browser can reach the service.
- Values of `numeric(20,8)` columns (`series_at`, `latest_value`) are written with at least two
  decimal places; a decimal of a graph template is written with the fixed scale of its column.
- A chunk is removed when any entity it references is restricted; a search fact lists these
  entities in `values.refs`.
- A total names no entity and carries no record provenance. Its columns are numbers, booleans
  and texts of closed lists; a value outside its list ends the request (500), and the home
  side refuses such a remote envelope.
- The group-size floor and the totals per cross-region session come from `policy/caps.yaml`
  only. A remote total with a group below the floor is refused whole (502
  `xregion_remote_invalid`), not trimmed.
- `restriction_check` skips the scope check for envelopes without a build and for totals from
  the other cell.
- `QUERY_ENGINE` reserves the fall-back to SQL translated at build time; the default is `ontop`.
- The live store has one barrier of its own for walls; this is a stated limit of the demo.
- (Branch 26) `catalog_lookup` has the kind `stale` (`GET /v1/products?stale=true` at the
  catalog), so "which data products are stale" has an operation; "which builds are live" has
  none on purpose: no platform operation reads the registry's list of builds, and an agent
  learns a build only from the `build` of its own envelopes.
- (Branch 26) A refusal of the MCP POST before any operation is named (header or revision) is
  HTTP 400 without an audit pair, like the other checks before step 6.
