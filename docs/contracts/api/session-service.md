# session-service

## 1. Purpose

`session-service` turns a verified Keycloak token into the platform's own session token, bound
to ONE wall scope, one region and one purpose, and it is the only signer of that token. It also
keeps the two-person approval records and knows which sessions are closed. It never reads
business data and never answers a question.

Terms used here (the rest are in `README.md`, section 7):

- **Exchanged token**: the person's Keycloak token whose audience is `ifp-platform-<cell>`
  (`tokens.md`, section 2.2). Called "the Keycloak token" below.
- **Open**: a session is open from the moment it is issued until it is closed or it expires.
- **JWKS**: the JSON document that holds Keycloak's public signing keys.

## 2. Runs as

| Item | Value (from `topology.yaml`) |
|---|---|
| Container | `session-service-<cell>` |
| Image | `ifp/session-service` (`services/session-service/`), `FROM ifp/python-base`; holds `generated/policy/data.json`, `generated/contracts/`, `generated/release.json` |
| Networks | `<cell>-control`, `<cell>-id-session`, `<cell>-platform-db`, `<cell>-systems`, `<cell>-xr` |
| Keys | own private folder (`assertion.key`, `session.key`) and the public folder, read-only |
| Memory limit | 160 MiB |
| Depends on | `keys-init-<cell>` completed, `platform-db-<cell>` healthy |

## 3. Settings

| Variable | Type | Default | Meaning |
|---|---|---|---|
| `IFP_CELL`, `IFP_REGION`, `IFP_SERVICE` | string | set by Compose | `eu`/`us`, `EU`/`US`, `session-service` |
| `IFP_KEYS_DIR`, `IFP_LOG_LEVEL` | string | `/run/ifp/keys`, `info` | as in `tokens.md`, 8.2 |
| `PLATFORM_DB_HOST` | string | `platform-db-<cell>` | database server |
| `PLATFORM_DB_PORT` | integer | `5432` | |
| `DB_NAME` | string | `session` | database name |
| `IFP_PW_SESSION_OWNER` | string | demo default | password of role `session_owner` (migrations only) |
| `IFP_PW_SESSION_APP` | string | demo default | password of role `session_app` |
| `KEYCLOAK_ISSUER` | string | `http://localhost:8082/realms/ifp` | expected `iss` |
| `KEYCLOAK_INTERNAL_URL` | string | `http://keycloak:8080` | where the JWKS is fetched |
| `PLATFORM_AUDIENCE` | string | `ifp-platform-<cell>` | expected `aud` |
| `OPA_URL` | string | `http://opa-<cell>:8181` | policy engine |
| `AUDIT_URL` | string | `http://audit-service-<cell>:8000` | audit service |
| `SESSION_TTL_SECONDS` | integer | `600` | life of a session token (`caps.session_ttl_seconds`) |
| `BUILD_TEST_TTL_SECONDS` | integer | `900` | life of a `build_test` session token |
| `APPROVAL_MAX_AUTH_AGE_SECONDS` | integer | `900` | "recent sign-in" for approval actions |
| `APPROVAL_PENDING_SECONDS` | integer | `1800` | how long a request waits for a decision |
| `APPROVAL_USE_SECONDS` | integer | `600` | how long an approved restriction or erasure may be used |
| `ALL_WALLS_WINDOW_SECONDS` | integer | `1800` | length of an all-walls window |
| `APPROVAL_TOKEN_TTL_SECONDS` | integer | `120` | life of an approval token |
| `KEYCLOAK_JWKS_CACHE_SECONDS` | integer | `600` | how long the JWKS is kept |

## 4. Credentials and what is checked in them

| Credential | Checked how |
|---|---|
| Service assertion (`X-IFP-Assertion`) | checks 1-8 of `tokens.md`, 1.2, on every path except health. The allow-list of each path is in section 5 |
| Keycloak token (`Authorization: Bearer`) | every check of `tokens.md`, 2.5: signature against the JWKS, `iss` = `KEYCLOAK_ISSUER`, `exp`, `aud` contains `PLATFORM_AUDIENCE`, `azp` is `ifp-portal-<cell>` or a registered `sys-<system>` client. Entitlements are read with `entitlements_from_claims` and from nothing else |
| Session token | never accepted here. `session-service` issues it; it does not consume it |

A registered system client is one for which a file `generated/contracts/<contract>.json` has
`caller.kind = "system"`; its client id is `sys-<caller.system>`.

A wall of a person counts only if `policy/walls.yaml` registers it for this cell
(`data.ifp.walls`). A wall scope is always looked up by id in `data.ifp.wall_scopes`; a request
never carries a list of walls.

## 5. API

All bodies are JSON. Unknown fields: 422 `validation_failed`. The shared error codes of
`README.md`, section 4.4, apply to every path and are not repeated in the tables.

| # | Method and path | Allowed callers (`iss`) | Also required |
|---|---|---|---|
| 5.1 | `GET /v1/keycloak/jwks` | `ask-service`, `oversight-service` | - |
| 5.2 | `GET /v1/contexts` | `ask-service` | Keycloak token |
| 5.3 | `POST /v1/sessions` | `ask-service` | Keycloak token |
| 5.4 | `POST /v1/steward-sessions` | `oversight-service` | Keycloak token |
| 5.5 | `POST /v1/system-sessions` | any `sys-*` identity (through `api-door`) | the system's Keycloak token |
| 5.6 | `POST /v1/build-test-sessions` | `projection-builder` | - |
| 5.7 | `POST /v1/xregion-sessions` | `xregion-broker` | the person's Keycloak token for this cell |
| 5.8 | `GET /v1/sessions/{sid}/state` | `query-api`, `steward-query`, `systems-query`, `xregion-query`, `llm-gateway` | - |
| 5.9 | `POST /v1/sessions/{sid}/close` | `ask-service`, `oversight-service`, `projection-builder`, `xregion-broker` | - |
| 5.10 | `POST /v1/approvals`, `GET /v1/approvals`, `GET /v1/approvals/{approval_id}`, `POST /v1/approvals/{approval_id}/decision`, `POST /v1/approvals/{approval_id}/cancel`, `POST /v1/approvals/{approval_id}/token` | `oversight-service` | Keycloak token |

### 5.1 `GET /v1/keycloak/jwks`

Hands Keycloak's public keys to the two services that must verify Keycloak tokens but have no
network to Keycloak. The keys are public; this path decides nothing.

Response 200: Keycloak's JWKS document, unchanged, with header `Cache-Control: max-age=600`.

```json
{ "keys": [ { "kid": "Zr1k...", "kty": "RSA", "alg": "RS256", "use": "sig",
              "n": "sXch...", "e": "AQAB" } ] }
```

Errors: 503 `identity_unavailable` (Keycloak cannot be reached and nothing is cached). No audit
event.

### 5.2 `GET /v1/contexts`

Lists the working contexts the person may hold in this cell, and which agents they may use in
each. No request body, no parameters.

A scope is listed when all of these hold: it belongs to this cell; it is not an all-walls scope;
its region is among the person's regions; every wall of it is among the person's walls; and at
least one agent the person's roles allow has a standing build for it (`role_agents` and
`standing_builds` of the policy data).

Response 200:

| Field | Type | Meaning |
|---|---|---|
| `person.sub` | string | Keycloak `sub` |
| `person.preferred_username`, `person.name` | string or null | display only |
| `person.roles`, `person.regions` | array of strings | from the token |
| `person.steward` | boolean | some role has `steward: true` in `role_agents` |
| `person.oversight` | boolean | some role has `oversight: true` |
| `person.all_walls` | boolean | some role has `all_walls: true` |
| `person.auth_time` | integer or null | the token's `auth_time` |
| `items[].context_id` | string | the wall scope id |
| `items[].label` | string | from `wall_scopes.yaml` |
| `items[].region` | string | |
| `items[].walls` | array of strings | the walls of the scope, sorted |
| `items[].walled` | boolean | `walls` is not empty |
| `items[].agents` | array of strings | agents the person may use here, in the order of `role_agents` |
| `items[].default_agent` | string | the first of `agents` |
| `other_cell_contexts` | array | `{ "cell", "context_id", "label", "region" }`: the wall scopes of the other cell that the same rules would list for this person, computed from the token's entitlements and the policy data. A hint for cross-region questions only: the other cell's own session service decides when it is asked |
| `next_cursor` | null | always null: the list is never cut |

```json
{
  "person": { "sub": "7d0c4d2e-3b57-4f0e-9a43-2a4c1e6f8b10", "preferred_username": "rob.risk",
              "name": "Rob Risk", "roles": ["risk-analyst"], "regions": ["EU"],
              "steward": false, "oversight": false, "all_walls": false,
              "auth_time": 1797844200 },
  "items": [
    { "context_id": "eu-m001", "label": "Mandate M-EU-001 (EU)", "region": "EU",
      "walls": ["M-EU-001"], "walled": true, "agents": ["risk"], "default_agent": "risk" },
    { "context_id": "eu-m002", "label": "Mandate M-EU-002 (EU)", "region": "EU",
      "walls": ["M-EU-002"], "walled": true, "agents": ["risk"], "default_agent": "risk" },
    { "context_id": "eu-public", "label": "Public (EU)", "region": "EU",
      "walls": [], "walled": false, "agents": ["research"], "default_agent": "research" }
  ],
  "other_cell_contexts": [],
  "next_cursor": null
}
```

A person with no entitlement in this cell gets 200 with `items: []` (that is a true statement
about them, not a refusal). No audit event. `opa` is not asked: nothing is granted here.

### 5.3 `POST /v1/sessions` - a session for one agent run

Request:

| Field | Type | Required | Meaning |
|---|---|---|---|
| `context_id` | string | yes | wall scope id |
| `agent` | string | yes | `research`, `risk`, `client`, `trading` or `ops` |
| `time_pair` | object | yes | `{ "mode": "latest" }` or `{ "mode": "fixed", "as_of": "<date>", "known_at": "<timestamp>" }`; `known_at` not in the future, `as_of` not after the date of `known_at` |
| `conversation_id` | string or null | yes | `cnv_` + 32 hex |
| `turn_id` | string or null | yes | `trn_` + 32 hex |
| `run_id` | string or null | yes | `run_` + 32 hex, made by `ask-service` |
| `question_hash` | string or null | yes | the keyed hash of the question (`tokens.md`, 3.4), 43 characters |

The four last fields are null only for a session that carries no question (a build request, a
feedback record, a history view).

```json
{
  "context_id": "eu-m001",
  "agent": "risk",
  "time_pair": { "mode": "latest" },
  "conversation_id": "cnv_a1b2c3d4e5f60718293a4b5c6d7e8f90",
  "turn_id": "trn_f0e1d2c3b4a5968778695a4b3c2d1e0f",
  "run_id": "run_3c9a7e1b5d2f4a6c8e0b1d3f5a7c9e1b",
  "question_hash": "p3Yk0n1mHq7uV9sXw2bD4fG6jL8zQ0rT1yU3iO5aS7c"
}
```

What happens, in this order:

1. The assertion and the Keycloak token are checked (section 4).
2. The scope is looked up by `context_id`. Unknown, of the other cell, or an all-walls scope:
   403 `not_entitled`.
3. Rules 1 and 2 of `tokens.md`, 3.2: region held, every wall of the scope held. The agent must
   be allowed for one of the person's roles and must have a standing build for the scope.
   Otherwise 403 `not_entitled`.
4. The rest is derived, never taken from the request: `contract` = the contract whose caller is
   this agent; `projection` and `purpose` from that contract; `holder` =
   `agent-<agent>-<scope slug>`; `aud` = `["query-api", "llm-gateway", "ontop-slot" (until branch 54),
   "catalog-api", "audit-service"]` (the slot audience `ontop-slot` until branch 54, `graph-slot`
   from branch 54: section 5.12).
5. `opa` is asked (`ifp/session/allow`, `api/opa-policy.md`, section 5). "No": 403
   `policy_denied`. Not reachable: 503 `policy_unavailable`.
6. The row is written to `ses.session` and the event `session.opened` is sent, in one database
   transaction. If the event cannot be written the transaction is rolled back: 503
   `audit_unavailable`.
7. The token is signed and returned.

Response 201:

| Field | Type | Meaning |
|---|---|---|
| `session_token` | string | the signed token (`tokens.md`, 3.1) |
| `session` | object | the same facts in clear: `sid`, `kind`, `sub`, `agent`, `projection`, `contract`, `holder`, `wall_scope`, `walls`, `all_walls`, `region`, `purpose`, `run_id`, `conversation_id`, `turn_id`, `time_pair`, `issued_at`, `expires_at`, `policy_decision_id` |
| `audit_ref` | string | id of the `session.opened` event |

```json
{
  "session_token": "eyJhbGciOiJFZERTQSIsInR5cCI6ImlmcC1zZXNzaW9uK2p3dCIsImtpZCI6ImV1LnNlc3Npb24tc2VydmljZS5zZXNzaW9uIn0.eyJpc3MiOiJzZXNzaW9uLXNlcnZpY2UifQ.c2lnbmF0dXJl",
  "session": {
    "sid": "ses_0b6e1f4a9c2d4e7f8a1b3c5d7e9f0a2b", "kind": "agent",
    "sub": "person:7d0c4d2e-3b57-4f0e-9a43-2a4c1e6f8b10",
    "agent": "risk", "projection": "risk", "contract": "risk", "holder": "agent-risk-m001",
    "wall_scope": "eu-m001", "walls": ["M-EU-001"], "all_walls": false, "region": "EU",
    "purpose": "risk_oversight",
    "run_id": "run_3c9a7e1b5d2f4a6c8e0b1d3f5a7c9e1b",
    "conversation_id": "cnv_a1b2c3d4e5f60718293a4b5c6d7e8f90",
    "turn_id": "trn_f0e1d2c3b4a5968778695a4b3c2d1e0f",
    "time_pair": { "mode": "latest" },
    "issued_at": "2026-12-21T09:15:00Z", "expires_at": "2026-12-21T09:25:00Z",
    "policy_decision_id": "d5b7c9e1-2f4a-4c6e-8b0d-1f3a5c7e9b2d"
  },
  "audit_ref": "evt_1a2b3c4d5e6f47890a1b2c3d4e5f6a7b"
}
```

Errors of this path:

| Status | Code | When |
|---|---|---|
| 403 | `not_entitled` | steps 2 and 3 |
| 403 | `policy_denied` | step 5 |
| 422 | `validation_failed` | wrong shape, unknown agent, impossible time pair |
| 503 | `policy_unavailable`, `audit_unavailable`, `identity_unavailable` | a dependency is down |

Audit: `session.opened` before the token is returned; `session.refused` for every refusal of
steps 2 to 5 (best effort: the refusal is returned even if the event cannot be written, with
`audit_ref: null`).

### 5.4 `POST /v1/steward-sessions` - a session for the steward route

Request:

| Field | Type | Required | Meaning |
|---|---|---|---|
| `all_walls` | boolean | yes | true = read every row of the cell |
| `approval_id` | string or null | yes | the approved `all_walls_session` record, for a data steward |

```json
{ "all_walls": true, "approval_id": "apr_7c6b5a4f3e2d1c0b9a8f7e6d5c4b3a29" }
```

Rules:

| Case | Rule | On failure |
|---|---|---|
| any | the person holds a role with `steward: true` (`data-steward`, `compliance-officer`) and this cell's region | 403 `not_entitled` |
| `all_walls` false | `wall_scope` = `<cell>-public`, `walls` = `[]` | - |
| `all_walls` true, compliance officer | `approval_id` must be null. Now minus `auth_time` is at most `ALL_WALLS_WINDOW_SECONDS`. The token gets `flags.all_walls_basis = "compliance_role"`, `flags.approval_id = null`, `flags.all_walls_exp = auth_time + 1800` | 403 `fresh_sign_in_required` |
| `all_walls` true, data steward | the record `approval_id` exists, has kind `all_walls_session`, status `approved`, `requested_by` equal to this person, `valid_until` in the future. The token gets `flags.all_walls_basis = "approval"`, `flags.approval_id`, `flags.all_walls_exp = valid_until` | 403 `all_walls_not_approved` |
| `all_walls` true | `wall_scope` = `<cell>-all`, `walls` = `[]`, `all_walls` = true | - |

The token: `kind = "steward"`, `agent = null`, `projection = null`, `contract = "steward"`,
`holder = null`, `run`, `cnv`, `trn`, `qh` = null, `tp = { "mode": "latest" }`,
`flags.steward = true`, `flags.oversight` = true exactly when one of the person's roles has
`oversight: true` in `policy/roles.yaml` (in the demo: `compliance-officer`), else false;
`purpose` = `compliance_oversight` for a compliance officer, else `stewardship`. Services that
show restricted entities or approval events require `flags.oversight` (`tokens.md`, 3.3). `aud` = `["steward-query", "ontop-steward" (until branch 54), "neo4j-steward", "catalog-api", "audit-service"]`, plus
`"ontop-steward-allwalls"` (until branch 54) and `"neo4j-steward-allwalls"` when `all_walls` is true. The two
Ontop names are until branch 54; the two Neo4j names are added from branch 46 (section 5.12). `exp` = `iat + 600`, never later than
`flags.all_walls_exp`.

`opa` is asked and the event is written exactly as in 5.3, steps 5 to 7. Response 201: the shape
of 5.3 (with `session.kind = "steward"`). Errors: those of 5.3, plus the two codes in the table.

### 5.5 `POST /v1/system-sessions` - a session for a registered system

Reached only through `api-door-<cell>`, which forwards `/session/v1/system-sessions` to this
path. The assertion's `aud` is `session-service` and its `pth` is `/v1/system-sessions` (the
path this service sees).

Request body: `{}`.

Rules:

| Rule | On failure |
|---|---|
| the Keycloak token is a client-credentials token whose `azp` is a registered `sys-<system>` client and which has the claim `ifp_system` | 403 `keycloak_client_not_allowed` |
| the assertion's `iss` equals `sys-<ifp_system>` | 403 `system_key_mismatch` |
| a contract with `caller.kind = "system"` and `caller.system = <ifp_system>` exists | 403 `not_entitled` |
| the scope is `<cell>-public` (rule 4 of `tokens.md`, 3.2). The request cannot name another | - |

The token: `kind = "system"`, `sub = "system:<system id>"`, `sub_type = "system"`, `roles = []`,
`agent = null`, `projection` = the projection the system's contract reuses, `contract` =
`sys-<system>`, `holder = "sys-<system>"`, `purpose = "system_integration"`, `run`, `cnv`, `trn`,
`qh` = null, `tp = { "mode": "latest" }`, `aud` = `["systems-query", "ontop-slot" (until branch 54),
"catalog-api", "audit-service"]` (`ontop-slot` until branch 54, `graph-slot` from 54; 5.12).

Response 201, in the shape of 5.3. Example:

```json
{
  "session_token": "eyJhbGciOiJFZERTQSJ9.eyJraW5kIjoic3lzdGVtIn0.c2ln",
  "session": {
    "sid": "ses_5e4d3c2b1a0f49e8d7c6b5a4f3e2d1c0", "kind": "system",
    "sub": "system:sample-dashboard", "agent": null, "projection": "ops",
    "contract": "sys-sample-dashboard", "holder": "sys-sample-dashboard",
    "wall_scope": "eu-public", "walls": [], "all_walls": false, "region": "EU",
    "purpose": "system_integration", "run_id": null, "conversation_id": null, "turn_id": null,
    "time_pair": { "mode": "latest" },
    "issued_at": "2026-12-21T09:15:00Z", "expires_at": "2026-12-21T09:25:00Z",
    "policy_decision_id": "3b2a1908-7f6e-4d5c-8b4a-39281706f5e4"
  },
  "audit_ref": "evt_2b3c4d5e6f7a48901b2c3d4e5f6a7b8c"
}
```

A system session is not closed by anyone; it ends at `expires_at`.

### 5.6 `POST /v1/build-test-sessions` - a session for the builder's publish tests

Assertion only; no person is involved.

| Field | Type | Required | Meaning |
|---|---|---|---|
| `projection` | string | yes | the projection being published |
| `wall_scope` | string | yes | wall scope id of this cell, not an all-walls scope |
| `time_pair` | object | yes | the time pair of the build |

```json
{ "projection": "risk", "wall_scope": "eu-m001", "time_pair": { "mode": "latest" } }
```

The token: `kind = "build_test"`, `sub = "service:projection-builder"`, `sub_type = "service"`,
`roles = []`, `agent = null`, `projection` as asked, `contract` = the agent contract of that
projection, `holder = null`, `purpose = "build_verification"`, `aud = ["ontop-slot"]` (until branch 54; `["graph-slot"]` from 54, 5.12),
`exp = iat + 900`. `opa` is asked and `session.opened` is written as in 5.3. Response 201 in the
shape of 5.3. Errors: 422 `validation_failed` (unknown projection or scope), 403
`policy_denied`, and the 503 codes.

### 5.7 `POST /v1/xregion-sessions` - an aggregate-only session

| Field | Type | Required | Meaning |
|---|---|---|---|
| `context_id` | string | yes | wall scope id of THIS cell |
| `agent` | string | yes | the agent whose projection is read |

```json
{ "context_id": "us-m001", "agent": "risk" }
```

Entitlement rules as in 5.3, steps 2 and 3. The token: `kind = "xregion"`, `holder = null`,
`purpose = "cross_region_aggregate"`, `flags.aggregate_only = true`, `run`, `cnv`, `trn`, `qh` =
null, `tp = { "mode": "latest" }`, `aud = ["xregion-query", "ontop-slot", "audit-service"]` (`ontop-slot` until branch 54
only, `graph-slot` from 54; 5.12).
Response 201 in the shape of 5.3.

Two rules of this path only (`tokens.md`, 2.5, states the first as its one exception):

- The Keycloak token was exchanged by the **other** cell's portal for this cell's audience. Its
  `azp` may be any client named `ifp-portal-<cell>` of the realm; every other check of
  `tokens.md`, 2.5, is unchanged (`aud` must contain this cell's `PLATFORM_AUDIENCE`).
- A person may open at most `caps.xregion_sessions_per_person_per_day` (20, from
  `policy/data.json`; there is no setting) sessions of this kind per UTC day (counted in
  `ses.session`). One more: 429 `xregion_budget_exhausted`, audited as
  `session.refused`.

### 5.8 `GET /v1/sessions/{sid}/state` - is this session still open?

Asked on every request by the query API instances and the gateway (check 7 of `tokens.md`, 3.3;
helper `ifp_common.session.require_open`). Never cached by the caller.

Response 200:

| Field | Type | Meaning |
|---|---|---|
| `sid` | string | |
| `open` | boolean | true when `closed_at` is null and `expires_at` is in the future |
| `expires_at` | string | |
| `closed_at` | string or null | |
| `close_reason` | string or null | `answer_filed`, `work_done`, `turn_failed`, `cancelled`, `revoked`, `expired` |

```json
{ "sid": "ses_0b6e1f4a9c2d4e7f8a1b3c5d7e9f0a2b", "open": false,
  "expires_at": "2026-12-21T09:25:00Z", "closed_at": "2026-12-21T09:16:41Z",
  "close_reason": "answer_filed" }
```

Errors: 404 `not_found` (no such session). The caller treats `open: false` and 404 alike as 401
`session_closed`, and any failure to get an answer as 503 `session_state_unavailable`. No audit
event.

### 5.9 `POST /v1/sessions/{sid}/close`

Assertion only: a session may outlive the person's 300-second Keycloak token, and closing must
never wait for a new one.

| Field | Type | Required | Meaning |
|---|---|---|---|
| `reason` | string | yes | `answer_filed` (the turn's answer was filed; sent by `ask-service`), `work_done` (a session that is not tied to a turn of this cell has done its work: steward, build test), `turn_failed`, `cancelled`. A cross-region session is closed with the reason of the turn it served, passed on by the broker |

```json
{ "reason": "answer_filed" }
```

Who may close which session (by the session's `kind`): `ask-service` closes `agent`;
`oversight-service` closes `steward`; `projection-builder` closes `build_test`; `xregion-broker`
closes `xregion`. Anyone else: 404 `not_found`.

Response 200: the body of 5.8 plus `audit_ref` (string or null). Closing a closed session
changes nothing and returns its first close. Closing an expired session records the close.

A session nobody closed: once a minute `session-service` looks for open sessions past
`expires_at`, records `close_reason = expired` and writes `session.closed` with
`closed_by = session-service`, `reason_code = expired`. `revoked` is set only by the cancel of
an approval (5.10). So every `session.opened` event gets its pair.

Audit: `session.closed` on the first close. If the event cannot be written the session is closed
all the same (closing only ever takes access away); the response then has `audit_ref: null` and
the log has the event `close_not_audited` at level `error`.

### 5.10 Approvals

The record and its fields are `tokens.md`, section 5.2; the rules are section 5.1. Every path
needs the Keycloak token of the person acting. Each refusal of a rule is audited as
`approval.refused` with its code.

**`POST /v1/approvals`** - request an action.

| Field | Type | Required | Meaning |
|---|---|---|---|
| `kind` | string | yes | `all_walls_session`, `restriction_add`, `restriction_remove`, `erasure` |
| `target` | object | yes | by kind, as in `tokens.md`, 5.2 |
| `reason_code` | string | yes | one of the six reason codes |

```json
{
  "kind": "restriction_add",
  "target": { "entities": [ { "class": "ifp:Issuer", "id": "ISS-GL-0042" },
                            { "class": "ifp:Instrument", "id": "INS-GL-0042" } ] },
  "reason_code": "inside_information"
}
```

Checks: the requester holds the role of the table in `tokens.md`, 5.1, and this cell's region
(403 `not_entitled`); signed in at most 900 seconds ago (403 `fresh_sign_in_required`); `target`
has the shape of its kind, at most 50 entities (422 `validation_failed`). Response 201: the
record, status `pending`. Audit: `approval.requested`.

```json
{
  "approval_id": "apr_4d3c2b1a0f9e8d7c6b5a4f3e2d1c0b9a", "kind": "restriction_add",
  "cell": "eu", "status": "pending",
  "requested_by": "0a1b2c3d-4e5f-4a6b-8c7d-9e0f1a2b3c4d",
  "requested_at": "2026-12-21T10:02:11Z", "request_auth_time": "2026-12-21T09:58:40Z",
  "target": { "entities": [ { "class": "ifp:Issuer", "id": "ISS-GL-0042" },
                            { "class": "ifp:Instrument", "id": "INS-GL-0042" } ] },
  "reason_code": "inside_information",
  "decided_by": null, "decided_at": null, "decision_auth_time": null,
  "valid_until": null, "used_at": null
}
```

**`GET /v1/approvals`** - list. Query parameters: `status`, `kind` (both optional), `limit`,
`cursor`. A compliance officer sees every record of this cell; a data steward sees their own
requests; anyone else: 403 `not_entitled`. Response 200: `{ "items": [ <record>, ... ],
"next_cursor": null }`, newest first.

**`GET /v1/approvals/{approval_id}`** - one record, same visibility; otherwise 404 `not_found`.

**`POST /v1/approvals/{approval_id}/decision`** - the second person decides.

Request: `{ "decision": "approve" }` or `{ "decision": "reject" }`.

| Check | On failure |
|---|---|
| the approver holds the approving role of the table and this cell's region | 403 `not_entitled` |
| the approver's `sub` differs from `requested_by` | 403 `same_person` |
| the approver signed in at most 900 seconds ago | 403 `fresh_sign_in_required` |
| the record is `pending` | 409 `approval_not_pending` |
| the record is at most 1800 seconds old (else its status becomes `expired`) | 410 `approval_expired` |

Response 200: the record with `status` `approved` or `rejected`, `decided_by`, `decided_at`,
`decision_auth_time`, and `valid_until` (approve only: `decided_at + 1800 s` for
`all_walls_session`, `decided_at + 600 s` for the other kinds). Audit: `approval.decided` with
`fields.step = "decided"` and `fields.decision` = `approved` or `rejected`. A record found too
old is audited as `approval.decided` with `step = "decided"`, `decision = "expired"`.

**`POST /v1/approvals/{approval_id}/cancel`** - the requester withdraws. No body. Allowed while
the record is `pending`, or `approved` and not yet used; otherwise 409 `approval_not_pending`.
Someone other than the requester: 404 `not_found`. The status becomes `cancelled`; every open
session issued under this approval is closed with reason `revoked`. Response 200: the record.
Audit: `approval.decided` with `fields.step = "cancelled"`, `decision = "cancelled"`, and one
`session.closed` per session.

**`POST /v1/approvals/{approval_id}/token`** - issue the one-use approval token (`tokens.md`,
5.3). No body. The Keycloak token must belong to the requester or the approver of the record.

| Check | On failure |
|---|---|
| kind is `restriction_add`, `restriction_remove` or `erasure` | 409 `approval_has_no_token` |
| the acting person is `requested_by` or `decided_by` | 404 `not_found` |
| status is `approved` | 409 `approval_already_used` if `used`; otherwise 409 `approval_not_approved` |
| now is not after `valid_until` (else the status becomes `expired`) | 410 `approval_expired` |

The record becomes `used` with `used_at` set before the token is returned. Response 201:

```json
{
  "approval_token": "eyJhbGciOiJFZERTQSIsInR5cCI6ImlmcC1hcHByb3ZhbCtqd3QifQ.eyJhcHIiOiJhcHJfNGQzYyJ9.c2ln",
  "expires_at": "2026-12-21T10:07:50Z",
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
                "valid_until": "2026-12-21T10:15:47Z", "used_at": "2026-12-21T10:05:50Z" }
}
```

Audit: `approval.decided` with `fields.step = "token_issued"`, `decision = "approved"`; the
executed action is audited by the service that executes it, with the same approval id. The
token's `aud` is
`registry-api` for the two restriction kinds and `audit-service` for `erasure`. If the action
then fails at the executing service, the token may be sent again within its 120 seconds; after
that the action needs a new request.

### 5.12 Audiences during the migration to Neo4j (drawing 07)

The audience names this service writes into `aud` change in two steps (`tokens.md`, 3.2):

| From | Slot audience in `agent`, `system`, `build_test` and `xregion` tokens | Steward audiences in `steward` tokens |
|---|---|---|
| today, up to branch 45 | `ontop-slot` (until branch 54) | `ontop-steward`, plus `ontop-steward-allwalls` when `all_walls` is true (until branch 54) |
| branch 46 | unchanged: `ontop-slot` (Neo4j slots accept it until branch 54) | the Ontop names (until branch 54) and `neo4j-steward`, plus `neo4j-steward-allwalls` when `all_walls` is true |
| branch 54 | `graph-slot`; `ontop-slot` is never written again from branch 54 | `neo4j-steward`, plus `neo4j-steward-allwalls` when `all_walls` is true |

- No setting chooses the names: each step is a change of this service's code in its branch.
- At the branch 54 cut-over the Neo4j supervisors still accept a token that carries only
  `ontop-slot` (from branch 54, for one lifetime) if its `exp` is at most 900 seconds after the supervisor's own start (one token
  lifetime: 600 s, 900 s for `build_test`), so a question in flight is not refused
  (`api/neo4j-supervisor.md`).
- Nothing else in a token changes when an agent switches engines: the engine is a setting of the
  query API instances (`api/query-api.md`, 4.5), not a claim.

## 6. Audit events it writes

Sent with `ifp_common.audit.AuditClient` to `POST /v1/events` at `audit-service`, with the
assertion only (no session token: this service is where sessions come from). The keys below are
the ones `api/audit-service.md`, section 6, lists for each type.

| Event | When | Ids given | `fields` |
|---|---|---|---|
| `release.loaded` | at every start | - | `release`, `ontology_version`, `compiler_version`, `parts`, `contract_versions` |
| `session.opened` | before a token is returned | `session_id`, `actor` (`person:<sub>`, `system:<id>` or `service:projection-builder`), `wall_scope`, `run_id`, `turn_id`, `conversation_id`, `decision_id` | `kind`, `agent`, `contract`, `purpose`, `holder`, `time_mode`, `all_walls`, `all_walls_basis`, `approval_id`, `expires_at`, `asked_by` (the calling service) |
| `session.refused` | a session is refused after the credentials checked out | `actor`, `wall_scope`, `decision_id` | `kind`, `agent`, `policy_reasons` (the policy's codes, or this service's own code in an array); `outcome` `refused`, `reason_code` = the code answered |
| `session.closed` | first close of a session | `session_id` (the audit service finds the opened event by it) | `closed_by` (the calling service, or `session-service` for a revoke); `reason_code` = the close reason (`answer_filed`, `work_done`, `turn_failed`, `cancelled`, `revoked`, `expired`) |
| `approval.requested` | a record is created | `actor` (the requester) | `approval_id`, `kind`, `reason_code`, `target_count` |
| `approval.decided` | decision, cancel, expiry, token issue | `actor` (who acted; the requester for an expiry) | `approval_id`, `kind`, `step` (`decided`, `cancelled`, `token_issued`), `decision` (`approved`, `rejected`, `cancelled`, `expired`) |
| `approval.refused` | a rule of 5.10 fails | `actor` | `approval_id` (null on a refused request), `kind`; `outcome` `refused`, `reason_code` = the code |
| `call.refused` | an assertion or Keycloak token fails | - | `caller` (the claimed caller, or null), `path`, `method`; `outcome` `refused`, `reason_code` = the code |

`target_count` is the number of entities in the record's `target` (1 for a removal or an
erasure, 0 for `all_walls_session`). The target itself is never put in an audit field: it stays
in `ses.approval`. A close whose event cannot be written is logged (`close_not_audited`) and
still closes the session.

## 7. Calls it makes

| Callee | What | When |
|---|---|---|
| `keycloak` | `GET <KEYCLOAK_INTERNAL_URL>/realms/ifp/protocol/openid-connect/certs`, no credential | at start, every 600 seconds, and on an unknown key id |
| `opa-<cell>` | `POST /v1/data/ifp/session` | before every session token |
| `audit-service-<cell>` | `POST /v1/events` | section 6 |
| `platform-db-<cell>` | database `session` as `session_owner` (migrations) and `session_app` | always |

## 8. Data it owns

Database `session`, schema `ses`: tables `ses.session` and `ses.approval`, exactly as
`data-model.md`, section 5.3. Migrations in `services/session-service/migrations/`, applied at
start with `ifp_common.migrate.apply_migrations` (advisory lock key `7203`). It writes no file.

## 9. Start-up and readiness

Before `/healthz` answers 200: settings loaded; keys loaded (`assertion.key`, `session.key`,
`public/keys.json`); migrations applied; `policy/data.json`, the contracts and `release.json`
loaded; `release.loaded` sent (retried in the background if `audit-service` is not up yet).

`/readyz` checks: `db` (a `SELECT 1`), `keys`, `identity` (a JWKS is cached or can be fetched),
`policy` (`GET /health` on `opa`), `audit` (`/healthz` of `audit-service`).

## 10. Failure behaviour

| Dependency down | What is refused | What still works |
|---|---|---|
| Keycloak, nothing cached | every path with a Keycloak token, and 5.1: 503 `identity_unavailable` | state, close, build-test sessions |
| Keycloak, keys cached | nothing, for up to 600 seconds, unless a token is signed with a new key | everything |
| `opa` | every session: 503 `policy_unavailable` | contexts, state, close, approvals |
| `audit-service` | every session, every approval change: 503 `audit_unavailable` | contexts, state, JWKS; close (not audited, logged) |
| `platform-db` | everything except 5.1: 503 `platform_db_unavailable` | JWKS |
| own restart | nothing after the restart; the replay cache of assertion ids is empty again for at most 70 seconds | everything: sessions and approvals are in the database |

A caller that cannot reach this service refuses with 503 `session_state_unavailable` (state) or
503 `session_service_unavailable` (anything else).

## 11. Test plan

Unit tests run in the image's `test` target with a PostgreSQL test container, a fake JWKS, a
fake `opa` and a fake audit service. Barrier cases are repeated against the running stack.

| # | Case | Expected |
|---|---|---|
| 1 | happy path: `rob.risk`, context `eu-m001`, agent `risk` | 201; token verifies; claims as in `tokens.md`, 3.1; one row in `ses.session`; `session.opened` written before the answer |
| 2 | contexts for each demo user | exactly the "Working contexts" column of `demo-world.md`, section 4; `nina.none` gets `items: []` |
| 3 | context not held (`clara.client` asks `eu-m002`) | 403 `not_entitled`; `session.refused` |
| 4 | scope of the other cell; an all-walls scope through `POST /v1/sessions` | 403 `not_entitled` |
| 5 | role may not use the agent (`clara.client`, agent `risk`); agent without a standing build for the scope (`rob.risk`, `risk`, `eu-public`) | 403 `not_entitled` |
| 6 | `opa` says no; `opa` stopped | 403 `policy_denied`; 503 `policy_unavailable`; no row, no token |
| 7 | audit service stopped | 503 `audit_unavailable`; no row, no token |
| 8 | Keycloak token: missing; bad signature; expired; audience `ifp-portal-eu` (not exchanged); audience of the other cell; `azp` unknown | 401 `unauthenticated`; 401 `keycloak_token_invalid` (twice); 401 `keycloak_wrong_audience` (twice); 403 `keycloak_client_not_allowed` |
| 9 | assertion: missing; replayed; wrong audience; other cell; caller not on the path's list (`agent-risk-m001` on `POST /v1/sessions`; `wall-tests` anywhere) | the codes of `tokens.md`, 1.2 |
| 10 | a request that names walls or a holder in the body | 422 `validation_failed` |
| 11 | a token never names two scopes: every issued token has one `wall_scope` and `walls` equal to that scope | pass for all five kinds |
| 12 | state: open; after close; after expiry; unknown id | `open` true; false with reason; false; 404 |
| 13 | close: by `ask-service`; twice; by a service that may not close that kind; with the audit service stopped | 200; 200 unchanged; 404; 200 with `audit_ref` null |
| 14 | system session: sample system | 201; scope `<cell>-public`; `holder` `sys-sample-dashboard` |
| 15 | system session: assertion of another identity with the system's token; a person's token | 403 `system_key_mismatch`; 403 `keycloak_client_not_allowed` |
| 16 | build-test session: by `projection-builder`; by `ask-service` | 201 with `exp = iat + 900`; 403 `caller_not_allowed` |
| 17 | steward session, not all walls: `stella.steward`; `rob.risk` | 201 with scope `<cell>-public`; 403 `not_entitled` |
| 18 | all walls, `carl.compliance` alone: signed in 60 s ago; signed in 31 minutes ago | 201 with basis `compliance_role`, `exp` not after `auth_time + 1800`; 403 `fresh_sign_in_required` |
| 19 | all walls, `stella.steward`: without approval; with an approval by `carl.compliance`; with someone else's approval; after `valid_until`; after cancel | 403 `all_walls_not_approved`; 201 with `flags.approval_id`; 403; 403; 403 and the open session is closed `revoked` |
| 20 | approval: Carl requests a restriction and approves it himself | 403 `same_person`; `approval.refused`; status stays `pending` |
| 21 | approval: Carl requests, Cora approves | status `approved`; events `approval.requested`, `approval.decided` |
| 22 | approval: requester signed in 16 minutes ago; approver signed in 16 minutes ago | 403 `fresh_sign_in_required` each |
| 23 | approval: decision by a risk analyst; decision on a decided record; decision after 1800 s | 403 `not_entitled`; 409 `approval_not_pending`; 410 `approval_expired` |
| 24 | approval token: issued once; asked again; for `all_walls_session`; after `valid_until`; by a third person | 201 (token verifies, `aud` `registry-api`, `exp = iat + 120`); 409 `approval_already_used`; 409 `approval_has_no_token`; 410 `approval_expired`; 404 |
| 25 | JWKS path: Keycloak up; Keycloak stopped after a fetch; Keycloak never reachable | 200; 200 from cache; 503 `identity_unavailable` |
| 26 | no audit event this service writes and no log line holds a token, a name or a question hash | pass |
| 27 | cross-region session: a token exchanged by the other cell's portal; the 21st session of one person in a day; a person without the context in this cell | 201 with `flags.aggregate_only` true; 429 `xregion_budget_exhausted`; 403 `not_entitled` |
| 28 | every audit event sent carries exactly the fields of section 6 for its type; `session.closed` is found by its `session_id` | pass (checked against a fake audit service that records the events) |
| 29 | (branch 46) a steward session, not all walls; an all-walls steward session | `aud` holds `neo4j-steward` beside `ontop-steward` (until branch 54); the all-walls one also `neo4j-steward-allwalls` and `ontop-steward-allwalls` |
| 30 | (from branch 54) agent, system, build-test and cross-region sessions; a steward session | `aud` holds `graph-slot` and no `ontop-slot`; the steward token holds no Ontop name |

## Choices made here

- One path per kind of session, so that each path has its own short allow-list.
- `ask-service` makes the run id and passes it in; the session service puts it in the token.
- `GET /v1/keycloak/jwks` hands Keycloak's public keys to `ask-service` and `oversight-service`,
  which must verify Keycloak tokens but have no network to Keycloak.
- State is `GET /v1/sessions/{sid}/state`; an unknown session is 404 and counts as closed.
- Closing needs the assertion only, and which service may close a session follows from the
  session's kind. A close is never blocked by the audit service.
- Sessions without an answer (steward, build test) are closed with the reason `work_done`; `answer_filed` is for a turn whose answer was filed. A session nobody closed is
  closed by the service itself with `expired`.
- "Each session" in the owner's answer on all-walls access is read as: one approved all-walls
  window of at most 1800 seconds. One approval by a named second person covers the requests the
  steward makes inside that window; each request opens its own short platform session (600 s),
  carries the `approval_id` in its token and is audited with it. A new window needs a new
  approval, and cancelling the approval closes the sessions opened under it at once.
- A steward session carries `flags.oversight` for a compliance officer.
- The cross-region budget per person and day is a cap of `policy/caps.yaml`, not a setting.
- A compliance officer's lone all-walls window is the 1800 seconds after their last sign-in.
- A data steward's all-walls session names its approval explicitly (`approval_id`).
- The approval token is issued by a separate call, to the requester or the approver, and only
  once: the record becomes `used` at that moment. A failed execution can be repeated only while
  that token lives (120 seconds); after that the action needs a new request.
- Cancelling an approval revokes the sessions opened under it (close reason `revoked`).
- Approval events carry the target as a count only (`target_count`). Issuing an approval token
  is audited as `approval.decided` with `step = "token_issued"`.
- A person with no entitlement gets an empty contexts list (200), because that is a fact about
  them; asking for a session they may not have is a refusal.
- `session.refused` is written best effort; a refusal is never held back by a failing audit call.
- (Branch 41, drawing 07) The slot audience stays `ontop-slot` until branch 54
  (Neo4j slots accept it) and becomes `graph-slot` once, in branch 54; the Neo4j steward
  audiences are added in branch 46, before the steward route switches in branch 53, so the
  switch needs no new token.
